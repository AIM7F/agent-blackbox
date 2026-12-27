# Windows Sandbox logon script. No host invocation, no internet or pre-existing install.
param([Parameter(Mandatory=$true)][string]$Nonce, [switch]$SessionZero, [switch]$ProbeDesktop)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$inputDir = 'C:\ABXInput'
$outputDir = 'C:\ABXResult'
if ($Nonce -notmatch '^[a-f0-9]{32}$' -or
    !(Test-Path -LiteralPath ($inputDir + '\nonce.txt') -PathType Leaf) -or
    [IO.File]::ReadAllText($inputDir + '\nonce.txt') -cne $Nonce -or
    !(Test-Path -LiteralPath $outputDir -PathType Container)) { exit 12 }
if ($SessionZero) {
    if (![Security.Principal.WindowsIdentity]::GetCurrent().IsSystem -or
        [Diagnostics.Process]::GetCurrentProcess().SessionId -ne 0 -or
        !(Test-Path -LiteralPath 'C:\Users\WDAGUtilityAccount' -PathType Container)) { exit 12 }
    $machine = Get-CimInstance Win32_ComputerSystem
    if ($machine.Manufacturer -ne 'Microsoft Corporation' -or $machine.Model -ne 'Virtual Machine') { exit 12 }
    $env:ABX_WSB_SESSION0 = '1'
} elseif ($env:USERNAME -ne 'WDAGUtilityAccount' -or
        [Security.Principal.WindowsIdentity]::GetCurrent().Name.Split('\')[-1] -ne 'WDAGUtilityAccount' -or
        [Diagnostics.Process]::GetCurrentProcess().SessionId -eq 0) { exit 12 }
$env:ABX_GUEST_NONCE = $Nonce
$report = [ordered]@{ result='INCOMPLETE'; nonce_sha256=(Get-FileHash -LiteralPath "$inputDir\nonce.txt").Hash.ToLowerInvariant()
                       stage='guest'; checks=[ordered]@{}; details=[ordered]@{} }
function Write-GuestStage([string]$name) {
    $report.stage = $name
    $snapshot = ConvertTo-Json -InputObject $report -Depth 7 -Compress
    [IO.File]::WriteAllText("$outputDir\state.json", $snapshot, [Text.UTF8Encoding]::new($false))
}
function Assert-Guest([string]$name, [bool]$ok) {
    $report.checks[$name] = $ok
    if (!$ok) { throw "check $name" }
}
function Wait-Guest([scriptblock]$condition, [int]$seconds) {
    $end = [DateTime]::UtcNow.AddSeconds($seconds)
    do {
        if (& $condition) { return $true }
        Start-Sleep -Milliseconds 250
    } while ([DateTime]::UtcNow -lt $end)
    return $false
}
function Test-GuestOffline {
    $active = @(Get-NetAdapter -ErrorAction Stop | Where-Object { $_.Status -eq 'Up' })
    $routes = @(Get-NetRoute -ErrorAction Stop | Where-Object { $_.DestinationPrefix -in '0.0.0.0/0','::/0' })
    return ($active.Count -eq 0 -and $routes.Count -eq 0)
}
function Invoke-TestProcess([string]$exe, [string]$arguments, [int]$limit) {
    $test = Start-Process -FilePath $exe -ArgumentList $arguments -WindowStyle Hidden -PassThru
    if (!$test.WaitForExit($limit * 1000)) { throw 'guest program timeout' }
    return $test.ExitCode
}
function Confirm-BlackboxPayload([string]$runtimeFile, [string]$phase) {
    if ($phase -notin @('installed','reinstalled','portable')) { throw 'Invalid package phase' }
    $name = 'payload-' + $phase
    $path = Join-Path $outputDir ($name + '.json')
    Assert-Guest ('runtime_' + $phase) ((Get-FileHash -LiteralPath $runtimeFile).Hash -ieq $meta.runtime)
    $parameters = '-I -B C:\BlackboxExercise\guest_payload.py --runtime "' + $runtimeFile + '" --phase ' + $phase + ' --report ' + $path
    $exitCode = Invoke-TestProcess $runtimeFile $parameters 90
    Assert-Guest $name ($exitCode -eq 0 -and (Test-Path -LiteralPath $path -PathType Leaf))
}
function Locate-Product {
    $folder = Join-Path $env:LOCALAPPDATA 'Programs'
    if ($SessionZero) { $folder = 'C:\BlackboxExercise\Installed' }
    if (!(Test-Path -LiteralPath $folder -PathType Container)) { return }
    Get-ChildItem -LiteralPath $folder -File -Filter 'Agent Blackbox.exe' -Recurse |
        Where-Object { $_.FullName -notmatch '\\resources\\' } |
        ForEach-Object { $_.FullName }
}

if ($ProbeDesktop) {
    # An idempotent readiness check only. Never run Setup from this branch.
    if ($SessionZero -or ![Environment]::UserInteractive -or ![Environment]::Is64BitProcess) { exit 13 }
    $vm = Get-CimInstance Win32_ComputerSystem
    if ($vm.Manufacturer -ne 'Microsoft Corporation' -or $vm.Model -ne 'Virtual Machine') { exit 14 }
    foreach ($folder in @($env:TEMP,$env:APPDATA,$env:LOCALAPPDATA)) {
        if (!$folder -or !(Test-Path -LiteralPath $folder -PathType Container)) { exit 15 }
    }
    if (!(Test-GuestOffline)) { exit 16 }
    if ([Environment]::GetFolderPath('ApplicationData') -ne $env:APPDATA -or
        [Environment]::GetFolderPath('LocalApplicationData') -ne $env:LOCALAPPDATA) { exit 17 }
    $report.stage = 'desktop-ready'
    $report.result = 'READY'
    [IO.File]::WriteAllText("$outputDir\ready.json", ($report | ConvertTo-Json -Compress), [Text.UTF8Encoding]::new($false))
    exit 0
}
try {
    Write-GuestStage 'preflight'
    $report.details.os_build = [Environment]::OSVersion.Version.Build
    $report.details.session_zero = [bool]$SessionZero
    $report.details.ui_attempted = $false
    Assert-Guest 'offline_at_start' (Test-GuestOffline)
    Assert-Guest 'fresh_guest' (!(Test-Path -LiteralPath 'C:\BlackboxExercise') -and
        !(Test-Path -LiteralPath "$env:APPDATA\Agent Blackbox") -and @(Locate-Product).Count -eq 0)
    $root = 'C:\BlackboxExercise'
    $null = New-Item -ItemType Directory -Path $root
    $meta = [IO.File]::ReadAllText("$inputDir\build.json") | ConvertFrom-Json
    Write-GuestStage 'integrity'
    $files = @('setup.exe','portable.zip','guest_ui.ps1','guest_offline.py','guest_payload.py')
    if ($SessionZero) { $files += 'guest_records.py' }
    $units = $null -ne $meta.PSObject.Properties['unit.zip']
    if ($units) { $files += @('guest_tests.py','unit.zip') }
    $relaunch = $null -ne $meta.PSObject.Properties['guest_relaunch.py']
    $drills = @('queue','acl' | Where-Object { $null -ne $meta.PSObject.Properties["guest_$_.py"] })
    if ($drills.Count) {
        if (!$SessionZero -or $units -or $relaunch -or $drills.Count -ne 1) { throw 'Invalid supplemental exercise' }
        $drill = $drills[0]
        $files += "guest_$drill.py"
    }
    if ($relaunch) {
        if (!$SessionZero -or $units) { throw 'Invalid application trial' }
        $files += 'guest_relaunch.py'
    }
    foreach ($name in $files) {
        $file = Join-Path $root $name
        Copy-Item -LiteralPath (Join-Path $inputDir $name) -Destination $file
        Assert-Guest ('hash_' + $name) ((Get-FileHash -LiteralPath $file).Hash -ieq $meta.$name)
    }
    # Windows PowerShell reads scripts without a BOM using the ANSI code page.
    $uiFile = "$root\guest_ui.ps1"
    [IO.File]::WriteAllText($uiFile, [IO.File]::ReadAllText($uiFile), [Text.UTF8Encoding]::new($true))
    . $uiFile
    Write-GuestStage 'install'
    # The guest's LocalSystem profile has different 32/64-bit filesystem views.
    # Use an explicit destination in this mode, never claim a default path test.
    $setupArgs = if ($SessionZero) { '/S /D=C:\BlackboxExercise\Installed' } else { '/S' }
    $report.details.custom_destination = [bool]$SessionZero
    $setup = Invoke-TestProcess "$root\setup.exe" $setupArgs 120
    $report.details.setup_exit = $setup
    Assert-Guest 'installer_finished' ($setup -eq 0)
    $products = @(Locate-Product)
    Assert-Guest 'per_user_install' ($products.Count -eq 1)
    $installed = $products[0]
    $dir = Split-Path -Parent $installed
    $runtime = Join-Path $dir 'resources\runtime\python.exe'
    Assert-Guest 'installed_binary' ((Get-FileHash -LiteralPath $installed).Hash -ieq $meta.binary)
    Assert-Guest 'installed_runtime' ((Get-FileHash -LiteralPath $runtime).Hash -ieq $meta.runtime)
    Confirm-BlackboxPayload $runtime 'installed'
    Write-GuestStage 'offline-service'
    $argsLine = '-I -B -u C:\BlackboxExercise\guest_offline.py --runtime "' + $runtime + '" --report C:\ABXResult\offline.json'
    $report.details.core_exit = Invoke-TestProcess $runtime $argsLine 160
    $report.checks['offline_core'] = ($report.details.core_exit -eq 0 -and (Test-Path -LiteralPath "$outputDir\offline.json" -PathType Leaf))
    if ($drills.Count) {
        if (!$report.checks['offline_core']) { throw 'Offline service is unavailable' }
        Write-GuestStage $drill
        Assert-Guest 'offline_before_drill' (Test-GuestOffline)
        $budget = if ($drill -eq 'queue') { 175 } else { 120 }
        $drillArgs = '-I -B -u C:\BlackboxExercise\guest_' + $drill + '.py --runtime "' + $runtime + '" --report C:\ABXResult\' + $drill + '.json'
        $report.details.drill_exit = Invoke-TestProcess $runtime $drillArgs $budget
        Assert-Guest 'offline_after_drill' (Test-GuestOffline)
        $report.checks[$drill] = ($report.details.drill_exit -eq 0 -and (Test-Path -LiteralPath "$outputDir\$drill.json" -PathType Leaf))
    }
    if ($units) {
        Write-GuestStage 'unit-suite'
        $unitArgs = '-I -B -u C:\BlackboxExercise\guest_tests.py --runtime "' + $runtime + '" --report C:\ABXResult\unit.json'
        $report.details.unit_exit = Invoke-TestProcess $runtime $unitArgs 270
        $report.checks['unit_suite'] = ($report.details.unit_exit -eq 0 -and (Test-Path -LiteralPath "$outputDir\unit.json" -PathType Leaf))
    }
    if ($SessionZero) {
        Write-GuestStage 'seed-history'
        $seedArgs = '-I -B -u C:\BlackboxExercise\guest_records.py --runtime "' + $runtime + '" --report C:\ABXResult\seed.json'
        $report.details.seed_exit = Invoke-TestProcess $runtime $seedArgs 60
        Assert-Guest 'history_seeded' ($report.details.seed_exit -eq 0 -and (Test-Path -LiteralPath "$outputDir\seed.json" -PathType Leaf))
    } else {
        Write-GuestStage 'installed-ui'
        $report.details.ui_attempted = $true
        $report.details.installed = Invoke-BlackboxGuestUi -Exe $installed -ReportRoot $outputDir -Mode 'installed'
        $report.checks['installed_ui'] = [bool]$report.details.installed.passed
    }
    Write-GuestStage 'uninstall'
    $uninstalls = @(Get-ChildItem -LiteralPath $dir -File -Filter 'Uninstall*.exe')
    Assert-Guest 'uninstaller_present' ($uninstalls.Count -eq 1)
    if ($SessionZero) {
        Assert-Guest 'no_running_ui' (@(Get-Process -Name 'Agent Blackbox' -ErrorAction SilentlyContinue).Count -eq 0)
    } else {
        Assert-Guest 'installed_ui_closed' ([bool]$report.details.installed.closed)
    }
    $saved = Join-Path $env:APPDATA 'Agent Blackbox\Library\library.sqlite'
    $retained = if (Test-Path -LiteralPath $saved -PathType Leaf) { (Get-FileHash -LiteralPath $saved).Hash } else { '' }
    $report.details.uninstall_exit = Invoke-TestProcess $uninstalls[0].FullName '/S' 90
    $report.checks['uninstall'] = ($report.details.uninstall_exit -eq 0 -and
        (Wait-Guest { !(Test-Path -LiteralPath $installed) } 50))
    $report.checks['history_retained'] = ($retained.Length -eq 64 -and (Test-Path -LiteralPath $saved) -and
        (Get-FileHash -LiteralPath $saved).Hash -eq $retained)
    if ($SessionZero) {
        Write-GuestStage 'reinstall'
        if (!$report.checks['uninstall'] -or !$report.checks['history_retained']) { throw 'uninstall failed' }
        $report.details.reinstall_exit = Invoke-TestProcess "$root\setup.exe" $setupArgs 150
        Assert-Guest 'reinstall' ($report.details.reinstall_exit -eq 0 -and
            (Get-FileHash -LiteralPath $installed).Hash -ieq $meta.binary -and
            (Get-FileHash -LiteralPath $runtime).Hash -ieq $meta.runtime)
        Confirm-BlackboxPayload $runtime 'reinstalled'
        Write-GuestStage 'reopen-history'
        $reopenArgs = '-I -B -u C:\BlackboxExercise\guest_records.py --runtime "' + $runtime + '" --report C:\ABXResult\reopen.json'
        $report.details.reopen_exit = Invoke-TestProcess $runtime $reopenArgs 60
        Assert-Guest 'reopened_records' ($report.details.reopen_exit -eq 0 -and (Test-Path -LiteralPath "$outputDir\reopen.json" -PathType Leaf))
        if ($relaunch) {
            Write-GuestStage 'application-restart'
            $report.details.application_trial = $true
            Assert-Guest 'application_isolated' ($SessionZero -and (Test-GuestOffline) -and
                $report.checks['offline_core'] -and $report.checks['history_retained'] -and
                @(Get-Process -Name 'Agent Blackbox' -ErrorAction SilentlyContinue).Count -eq 0)
            $relaunchArgs = '-I -B -u C:\BlackboxExercise\guest_relaunch.py --runtime "' + $runtime + '" --report C:\ABXResult\relaunch.json'
            $report.details.relaunch_exit = Invoke-TestProcess $runtime $relaunchArgs 205
            Assert-Guest 'application_restart' ($report.details.relaunch_exit -eq 0 -and
                (Test-Path -LiteralPath "$outputDir\relaunch.json" -PathType Leaf))
        }
    } else {
        Write-GuestStage 'portable-extract'
        Expand-Archive -LiteralPath "$root\portable.zip" -DestinationPath $root -ErrorAction Stop
        $portable = Join-Path $root 'Agent Blackbox\App\Agent Blackbox.exe'
        $ownerPath = Join-Path $root 'Agent Blackbox\UserData\.agent-blackbox-owner'
        Assert-Guest 'portable_binary' ((Get-FileHash -LiteralPath $portable).Hash -ieq $meta.binary)
        Confirm-BlackboxPayload "$root\Agent Blackbox\App\resources\runtime\python.exe" 'portable'
        Assert-Guest 'fresh_portable' (!(Test-Path -LiteralPath $ownerPath))
        Write-GuestStage 'portable-ui'
        $report.details.portable = Invoke-BlackboxGuestUi -Exe $portable -ReportRoot $outputDir -Mode 'portable'
        $report.checks['portable_ui'] = [bool]$report.details.portable.passed
        $report.checks['portable_history'] = (Test-Path -LiteralPath "$root\Agent Blackbox\UserData\Library\library.sqlite" -PathType Leaf)
        $report.checks['portable_ownership'] = (Test-Path -LiteralPath $ownerPath -PathType Leaf)
        $report.checks['libraries_separate'] = ($retained.Length -eq 64 -and (Test-Path -LiteralPath $saved) -and
            (Get-FileHash -LiteralPath $saved).Hash -eq $retained)
    }
    Assert-Guest 'offline_at_end' (Test-GuestOffline)
    if ($report.checks.Values -notcontains $false) { $report.result = 'PASS' } else { $report.result = 'FAIL' }
    Write-GuestStage 'finished'
} catch {
    $report.result = 'FAIL'
    $report.details.error_type = $_.Exception.GetType().Name
    $report.details.line = $_.InvocationInfo.ScriptLineNumber
}
$payload = ConvertTo-Json -InputObject $report -Depth 8
[IO.File]::WriteAllText("$outputDir\result.json", $payload, [Text.UTF8Encoding]::new($false))
