param([Parameter(Mandatory)][ValidateSet('Register','Unregister','Check','Apply')][string]$Mode)

$ErrorActionPreference = 'Stop'
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$taskName = "Vidyum Background Update $sid"
$appExe = Join-Path $PSScriptRoot 'YoutubePro.exe'

if ($Mode -eq 'Register') {
    $hostExe = Join-Path $PSScriptRoot 'VidyumUpdateHost.exe'
    $action = New-ScheduledTaskAction -Execute $hostExe -Argument 'Check' -WorkingDirectory $PSScriptRoot
    $task = Get-ScheduledTask -TaskName $taskName -TaskPath '\' -ErrorAction SilentlyContinue
    if ($task) {
        if ($task.Actions.Count -ne 1 -or $task.Actions[0].Execute -ne $hostExe -or
            $task.Actions[0].Arguments -ne 'Check' -or $task.Actions[0].WorkingDirectory -ne $PSScriptRoot) {
            Set-ScheduledTask -TaskName $taskName -TaskPath '\' -Action $action | Out-Null
        }
        exit 0
    }
    $interval = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(30) -RepetitionInterval (New-TimeSpan -Minutes 30)
    $logon = New-ScheduledTaskTrigger -AtLogOn -User $sid
    $principal = New-ScheduledTaskPrincipal -UserId $sid -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 20)
    Register-ScheduledTask -TaskName $taskName -TaskPath '\' -Action $action -Trigger @($interval, $logon) `
        -Principal $principal -Settings $settings -Force | Out-Null
    exit 0
}

if ($Mode -eq 'Unregister') {
    if (Get-ScheduledTask -TaskName $taskName -TaskPath '\' -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $taskName -TaskPath '\' -Confirm:$false
    }
    exit 0
}

if ($Mode -eq 'Check') {
    $env:VIDYUM_UPDATE_PLAN = [IO.Path]::GetTempFileName()
    try {
        Start-Process -FilePath $appExe -ArgumentList '--background-update' -Wait
        $payload = Get-Content -LiteralPath $env:VIDYUM_UPDATE_PLAN -Raw -Encoding UTF8
        if (-not $payload) { exit 0 }
        $plan = $payload | ConvertFrom-Json
    } finally {
        Remove-Item -LiteralPath $env:VIDYUM_UPDATE_PLAN -Force
    }
} else {
    $plan = $env:VIDYUM_UPDATE_PLAN | ConvertFrom-Json
    $parent = Get-Process -Id $plan.parent -ErrorAction SilentlyContinue
    if ($parent -and -not $parent.WaitForExit(30000)) { exit 1 }
}

$restart = $Mode -eq 'Apply'
$created = $false
$guard = [Threading.Mutex]::new($false, 'Local\VideoDownloaderPro.Desktop', [ref]$created)
$success = $false
try {
    if (-not $created) { exit 0 }
    if (-not $restart -and (Test-Path -LiteralPath $plan.disabled)) { exit 0 }
    $installer = $plan.installer
    $inputFile = [IO.File]::OpenRead($installer)
    try {
        $sha256 = [Security.Cryptography.SHA256]::Create()
        try { $digest = [BitConverter]::ToString($sha256.ComputeHash($inputFile)).Replace('-', '') }
        finally { $sha256.Dispose() }
    } finally {
        $inputFile.Dispose()
    }
    if ($digest -ne $plan.sha256) {
        throw 'The update installer hash changed.'
    }
    # The app displays this only when its bundled version matches the target.
    $notes = $plan.notes
    $pending = "$notes.pending"
    [IO.File]::Copy($plan.staged_notes, $pending, $true)
    if ([IO.File]::Exists($notes)) { [IO.File]::Replace($pending, $notes, [NullString]::Value) }
    else { [IO.File]::Move($pending, $notes) }
    $startInfo = New-Object Diagnostics.ProcessStartInfo
    $startInfo.FileName = $installer
    $startInfo.UseShellExecute = $false
    $startInfo.Arguments = '/CURRENTUSER /VERYSILENT /SUPPRESSMSGBOXES /SP- /NORESTART /NOCLOSEAPPLICATIONS /VIDYUMUPDATE=1'
    $setup = [Diagnostics.Process]::Start($startInfo)
    $setup.WaitForExit()
    $success = $setup.ExitCode -eq 0
} finally {
    $guard.Dispose()
    if ($restart) {
        $appStart = New-Object Diagnostics.ProcessStartInfo
        $appStart.FileName = $appExe
        $appStart.UseShellExecute = $false
        $appStart.EnvironmentVariables['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
        [Diagnostics.Process]::Start($appStart).Dispose()
    }
}
if (-not $success) { exit 1 }
