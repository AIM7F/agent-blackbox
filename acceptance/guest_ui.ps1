# Dot-source inside the disposable Windows Sandbox guest. No work at import.
# The caller serializes the small result. Never export UI trees, paths or images.
function Invoke-BlackboxGuestUi {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory = $true)][string] $Exe,
        [Parameter(Mandatory = $true)][string] $ReportRoot,
        [Parameter(Mandatory = $true)][ValidateSet('installed', 'portable')][string] $Mode
    )

    $ErrorActionPreference = 'Stop'
    Set-StrictMode -Version 3.0

    # Require the actual Windows identity as well as the sandbox-only marker.
    # No process lookup, assembly load or UI access is allowed before this gate.
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $interactiveGuest = $env:USERNAME -ieq 'WDAGUtilityAccount' -and $identity.Name.Split('\')[-1] -ieq 'WDAGUtilityAccount'
    $headlessGuest = $env:ABX_WSB_SESSION0 -eq '1' -and $identity.IsSystem -and
        [Diagnostics.Process]::GetCurrentProcess().SessionId -eq 0 -and
        [IO.Directory]::Exists('C:\Users\WDAGUtilityAccount')
    if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT -or
        -not ($interactiveGuest -or $headlessGuest)) {
        throw 'guest_ui_identity_required'
    }
    $marker = 'C:\ABXInput\nonce.txt'
    $nonce = $env:ABX_GUEST_NONCE
    if ([string]::IsNullOrWhiteSpace($nonce) -or $nonce -notmatch '^[\x21-\x7e]{1,256}$' -or
        -not [IO.File]::Exists($marker) -or ([IO.FileInfo]::new($marker)).Length -ne $nonce.Length -or
        -not [string]::Equals([IO.File]::ReadAllText($marker, [Text.Encoding]::ASCII),
            $nonce, [StringComparison]::Ordinal)) {
        throw 'guest_ui_nonce_required'
    }

    $target = [IO.Path]::GetFullPath($Exe)
    $programs = [IO.Path]::Combine([Environment]::GetFolderPath('LocalApplicationData'), 'Programs') + '\'
    if ($headlessGuest) { $programs = 'C:\BlackboxExercise\Installed\' }
    $portableExe = 'C:\BlackboxExercise\Agent Blackbox\App\Agent Blackbox.exe'
    if ($Exe -notmatch '^C:\\' -or $ReportRoot -notmatch '^C:\\' -or
        [IO.Path]::GetFileName($target) -ine 'Agent Blackbox.exe' -or
        ($Mode -eq 'portable' -and $target -ine $portableExe) -or
        ($Mode -eq 'installed' -and -not $target.StartsWith($programs, [StringComparison]::OrdinalIgnoreCase)) -or
        -not [IO.File]::Exists($target) -or -not [IO.Directory]::Exists($ReportRoot)) {
        throw 'guest_ui_layout_required'
    }

    $clock = [Diagnostics.Stopwatch]::StartNew()
    $result = [ordered]@{
        mode = $Mode
        stage = 'automation'
        attached = $false
        view_found = $false
        cta_found = $false
        language = $null
        settings_found = $false
        claude_disabled = $false
        antigravity_disabled = $false
        provider_evidence = 'UI controls only; no provider installed or launched by this check'
        tray_before = 'unknown'
        tray_disabled = $false
        close_requested = $false
        closed = $false
        exit_code = $null
        passed = $false
        elapsed_ms = 0
    }

    function Get-BlackboxGuestProcess {
        # Browser, renderer and GPU helper processes share a filename.
        foreach ($item in @(Get-Process -Name 'Agent Blackbox' -ErrorAction SilentlyContinue)) {
            try {
                if (-not $item.HasExited -and
                    [string]::Equals($item.Path, $target, [StringComparison]::OrdinalIgnoreCase)) {
                    $item
                }
            } catch [System.InvalidOperationException] {
                # A short-lived helper may exit during enumeration.
            }
        }
    }

    function Wait-BlackboxGuestValue {
        param([scriptblock] $Read, [int] $Seconds = 10)
        $limit = $clock.ElapsedMilliseconds + 1000 * $Seconds
        do {
            try {
                $value = & $Read
                if ($null -ne $value) { return $value }
            } catch [System.Windows.Automation.ElementNotAvailableException] {
                # Chromium may replace its accessibility subtree on navigation.
            } catch [System.Runtime.InteropServices.COMException] {
                # Re-query the same verified window only.
            }
            Start-Sleep -Milliseconds 250
        } while ($clock.ElapsedMilliseconds -lt $limit)
        throw 'guest_ui_timeout'
    }

    function Find-BlackboxGuestControl {
        param([string] $Caption, [switch] $Visible, [switch] $TextOnly)
        if ($owner.HasExited) { throw 'guest_ui_owner_exited' }
        $window = [System.Windows.Automation.AutomationElement]::FromHandle($handle)
        if ($window.Current.ProcessId -ne $owner.Id) { throw 'guest_ui_owner_changed' }
        $condition = [System.Windows.Automation.PropertyCondition]::new(
            [System.Windows.Automation.AutomationElement]::NameProperty, $Caption)
        $nodes = $window.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condition)
        foreach ($node in $nodes) {
            $info = $node.Current
            if ($TextOnly) {
                if ($info.ControlType -eq [System.Windows.Automation.ControlType]::Text) { return $node }
                continue
            }
            if ($info.ControlType -ne [System.Windows.Automation.ControlType]::Button -and
                $info.ControlType -ne [System.Windows.Automation.ControlType]::CheckBox) { continue }
            if ($Visible -and ($info.IsOffscreen -or -not $info.IsEnabled -or
                $info.BoundingRectangle.Width -le 0 -or $info.BoundingRectangle.Height -le 0 -or
                -not $window.Current.BoundingRectangle.IntersectsWith($info.BoundingRectangle))) { continue }
            return $node
        }
    }

    function Read-BlackboxGuestToggle {
        param($Control)
        $pattern = $null
        if ($Control.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern, [ref]$pattern)) {
            return $pattern.Current.ToggleState.ToString()
        }
        return 'unknown'
    }

    function Read-BlackboxGuestTray {
        param($Control)
        $actual = Read-BlackboxGuestToggle $Control
        if ($actual -in @('On', 'Off')) { return $actual }
        # Some Chromium versions expose role=switch as an invokable button.
        if (Find-BlackboxGuestControl $captions.trayOn -TextOnly) { return 'On' }
        if (Find-BlackboxGuestControl $captions.trayOff -TextOnly) { return 'Off' }
        return 'unknown'
    }

    function Invoke-BlackboxGuestAction {
        param($Control)
        $name = $Control.Current.Name
        if ($name -notin @($captions.settings, $captions.tray) -or -not $Control.Current.IsEnabled) {
            throw 'guest_ui_unexpected_action'
        }
        $pattern = $null
        if ($name -eq $captions.tray -and
            $Control.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern, [ref]$pattern)) {
            $pattern.Toggle()
        } elseif ($Control.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$pattern)) {
            $pattern.Invoke()
        } else {
            throw 'guest_ui_action_unsupported'
        }
    }

    try {
        Add-Type -AssemblyName WindowsBase, UIAutomationTypes, UIAutomationClient
        $result.stage = 'window'
        $result.attached = @(Get-BlackboxGuestProcess).Count -gt 0
        if (-not $result.attached) {
            # Target only the current guest's window, including a private session-zero desktop.
            $null = Start-Process -FilePath $target -WorkingDirectory ([IO.Path]::GetDirectoryName($target)) -WindowStyle Normal -ArgumentList '--force-renderer-accessibility'
        }
        $owner = Wait-BlackboxGuestValue -Seconds 35 -Read {
            $windows = @(Get-BlackboxGuestProcess | Where-Object {
                $_.MainWindowHandle -ne [IntPtr]::Zero -and $_.MainWindowTitle -ceq 'Agent Blackbox'
            })
            if ($windows.Count -gt 1) { throw 'guest_ui_multiple_windows' }
            if ($windows.Count -eq 1) { $windows[0] }
        }
        # Keep a live process handle for exit status, including post-installer launches.
        $null = $owner.Handle
        $handle = $owner.MainWindowHandle
        $labels = @{
            zh = @{
                cta = '选择工程文件夹'
                settings = '设置'
                tray = '关闭窗口后继续保护'
                trayOn = '从系统托盘重新打开或完全退出。'
                trayOff = '关闭窗口将退出软件，停止自动保护。'
                allow = '允许启动 '
            }
            en = @{
                cta = 'Choose project folder'
                settings = 'Settings'
                tray = 'Keep protecting after closing the window'
                trayOn = 'Reopen or quit from the system tray.'
                trayOff = 'Closing the window quits the app and stops automatic protection.'
                allow = 'Allow launching '
            }
        }
        $result.stage = 'first_view'
        $language = Wait-BlackboxGuestValue -Seconds 25 -Read {
            foreach ($locale in @('zh', 'en')) {
                if (Find-BlackboxGuestControl $labels[$locale].cta -Visible) { return $locale }
            }
        }
        $result.language = $language
        $result.cta_found = $true
        $result.view_found = $true
        $captions = $labels[$language]

        $result.stage = 'settings'
        $settings = Wait-BlackboxGuestValue { Find-BlackboxGuestControl $captions.settings -Visible }
        Invoke-BlackboxGuestAction $settings
        $tray = Wait-BlackboxGuestValue { Find-BlackboxGuestControl $captions.tray -Visible }
        $result.settings_found = $true

        # Inspect only. Disabled controls on a provider-free machine cannot prove
        # the separate service-side launch policy or the state of real accounts.
        $result.stage = 'provider_controls'
        foreach ($provider in @('Claude Code', 'Antigravity CLI')) {
            try {
                $control = Wait-BlackboxGuestValue -Seconds 5 -Read {
                    Find-BlackboxGuestControl ($captions.allow + $provider)
                }
                $disabled = -not $control.Current.IsEnabled -and (Read-BlackboxGuestToggle $control) -ne 'On'
                if ($provider -eq 'Claude Code') { $result.claude_disabled = $disabled }
                else { $result.antigravity_disabled = $disabled }
            } catch {
                # Retain a failed observation and still attempt a clean exit.
            }
        }

        $result.stage = 'tray'
        $tray = Wait-BlackboxGuestValue { Find-BlackboxGuestControl $captions.tray -Visible }
        $result.tray_before = Read-BlackboxGuestTray $tray
        if ($result.tray_before -eq 'On') { Invoke-BlackboxGuestAction $tray }
        elseif ($result.tray_before -ne 'Off') { throw 'guest_ui_unknown_tray' }
        $result.tray_disabled = Wait-BlackboxGuestValue {
            $switch = Find-BlackboxGuestControl $captions.tray -Visible
            if ($switch -and (Read-BlackboxGuestTray $switch) -eq 'Off') { $true }
        }

        $result.stage = 'close'
        $owner.Refresh()
        if ($owner.HasExited -or $owner.MainWindowHandle -ne $handle -or
            -not [string]::Equals($owner.Path, $target, [StringComparison]::OrdinalIgnoreCase)) {
            throw 'guest_ui_window_changed'
        }
        $result.close_requested = $owner.CloseMainWindow()
        if (-not $result.close_requested -or -not $owner.WaitForExit(20000)) {
            throw 'guest_ui_close_timeout'
        }
        $result.exit_code = $owner.ExitCode
        $result.closed = Wait-BlackboxGuestValue -Seconds 10 -Read {
            if (@(Get-BlackboxGuestProcess).Count -eq 0) { $true }
        }
        if (-not $result.claude_disabled -or -not $result.antigravity_disabled) {
            $result.stage = 'provider_controls'
        } elseif ($result.exit_code -eq 0) {
            $result.stage = 'complete'
            $result.passed = $true
        }
    } catch {
        # The stage and individual observations are sufficient for diagnostics.
        # Do not serialize native errors, account identifiers or machine paths.
        $result.passed = $false
        $result.error_type = $_.Exception.GetType().Name
        $result.line = $_.InvocationInfo.ScriptLineNumber
    } finally {
        $result.elapsed_ms = $clock.ElapsedMilliseconds
    }
    return $result
}
