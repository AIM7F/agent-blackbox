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
    $guestSession = [Diagnostics.Process]::GetCurrentProcess().SessionId
    # Keep the evidence small. Keys identify our own controls, never UI text,
    # window titles, user names, paths, process IDs or accessibility trees.
    $controls = [ordered]@{}
    foreach ($key in @('cta_zh', 'cta_en', 'settings', 'tray', 'claude', 'antigravity')) {
        $controls[$key] = [ordered]@{
            name_found = $false
            kind = 'none'
            offscreen = $false
            visible = $false
            enabled = $false
            toggle = $false
            invoke = $false
            scrolled = $false
            state = 'unknown'
            outcome = 'not_checked'
        }
    }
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
        provider_evidence = 'ui_controls_only'
        backend_policy_verified = $false
        diagnostics = [ordered]@{
            windowless_match = $false
            other_title = $false
            ignored_dialog = $false
            launch_requested = $false
            verified_window = $false
            tray_read = 'unknown'
            controls = $controls
        }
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
                if (-not $item.HasExited -and $item.SessionId -eq $guestSession -and
                    [string]::Equals($item.Path, $target, [StringComparison]::OrdinalIgnoreCase)) {
                    $item
                }
            } catch [System.InvalidOperationException] {
                # A short-lived helper may exit during enumeration.
            }
        }
    }

    function Get-BlackboxGuestWindow {
        $match = $null
        foreach ($candidate in @(Get-BlackboxGuestProcess)) {
            try {
                $hwnd = $candidate.MainWindowHandle
                if ($hwnd -eq [IntPtr]::Zero) {
                    $result.diagnostics.windowless_match = $true
                    continue
                }
                if ($candidate.MainWindowTitle -cne 'Agent Blackbox') {
                    $result.diagnostics.other_title = $true
                    continue
                }
                # Native startup errors can have the same title as the Electron
                # window. Do not attach to them or interact with their buttons.
                $rootElement = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
                if ($rootElement.Current.ProcessId -ne $candidate.Id) { continue }
                if ($rootElement.Current.ClassName -eq '#32770') {
                    $result.diagnostics.ignored_dialog = $true
                    continue
                }
            } catch [System.InvalidOperationException] {
                continue
            }
            if ($null -ne $match) { throw 'guest_ui_multiple_windows' }
            $match = $candidate
        }
        return $match
    }

    function Get-BlackboxGuestRoot {
        $owner.Refresh()
        if ($owner.HasExited) { throw 'guest_ui_owner_exited' }
        if ($owner.SessionId -ne $guestSession -or $owner.MainWindowHandle -ne $handle -or
            $owner.MainWindowTitle -cne 'Agent Blackbox' -or
            -not [string]::Equals($owner.Path, $target, [StringComparison]::OrdinalIgnoreCase)) {
            throw 'guest_ui_window_changed'
        }
        $verified = [System.Windows.Automation.AutomationElement]::FromHandle($handle)
        if ($verified.Current.ProcessId -ne $owner.Id -or $verified.Current.ClassName -eq '#32770') {
            throw 'guest_ui_owner_changed'
        }
        return $verified
    }

    function Wait-BlackboxGuestValue {
        param([scriptblock] $Read, [int] $Seconds = 10, [switch] $Optional)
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
        if (-not $Optional) { throw 'guest_ui_timeout' }
    }

    function Find-BlackboxGuestControl {
        param([string] $Caption, [string] $Key, [switch] $Visible, [switch] $TextOnly)
        $window = Get-BlackboxGuestRoot
        if (-not $TextOnly) {
            $probe = $controls[$Key]
            $probe.outcome = 'not_found'
        }
        $condition = [System.Windows.Automation.PropertyCondition]::new(
            [System.Windows.Automation.AutomationElement]::NameProperty, $Caption)
        $nodes = $window.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condition)
        foreach ($node in $nodes) {
            $info = $node.Current
            if ($TextOnly) {
                if ($info.ControlType -eq [System.Windows.Automation.ControlType]::Text) { return $node }
                continue
            }
            $probe.name_found = $true
            $isButton = $info.ControlType -eq [System.Windows.Automation.ControlType]::Button
            $isCheck = $info.ControlType -eq [System.Windows.Automation.ControlType]::CheckBox
            $isSwitch = $Key -in @('tray', 'claude', 'antigravity')
            $togglePattern = $null
            $canToggle = $node.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern, [ref]$togglePattern)
            # A switch may also have a static label with the exact same name.
            # Accept custom switch roles only when they expose TogglePattern.
            if (-not ($isButton -or ($isSwitch -and ($isCheck -or $canToggle)))) {
                if ($probe.outcome -eq 'not_found') {
                    $probe.kind = 'other'
                    $probe.outcome = 'unsupported_type'
                }
                continue
            }
            $invokePattern = $null
            $probe.kind = if ($isButton) { 'button' } elseif ($isCheck) { 'checkbox' } else { 'toggle' }
            $probe.enabled = $info.IsEnabled
            $probe.toggle = $canToggle
            $probe.invoke = $node.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$invokePattern)
            $probe.offscreen = $info.IsOffscreen
            $probe.visible = -not $info.IsOffscreen -and $info.BoundingRectangle.Width -gt 0 -and
                $info.BoundingRectangle.Height -gt 0 -and
                $window.Current.BoundingRectangle.IntersectsWith($info.BoundingRectangle)
            if ($Visible -and -not $probe.visible) {
                $probe.outcome = 'not_visible'
                # The welcome CTA must already be visible. Scroll only an
                # identified settings control, then re-query it on the next poll.
                if ($Key -in @('settings', 'tray') -and -not $probe.scrolled) {
                    $scroll = $null
                    if ($node.TryGetCurrentPattern([System.Windows.Automation.ScrollItemPattern]::Pattern, [ref]$scroll)) {
                        $probe.scrolled = $true
                        $scroll.ScrollIntoView()
                    }
                }
                continue
            }
            if ($Visible -and -not $probe.enabled) { $probe.outcome = 'disabled'; continue }
            $probe.outcome = 'found'
            return $node
        }
    }

    function Read-BlackboxGuestToggle {
        param($Control)
        $pattern = $null
        if ($Control.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern, [ref]$pattern)) {
            $state = $pattern.Current.ToggleState.ToString()
            if ($state -in @('On', 'Off')) { return $state }
            return 'indeterminate'
        }
        return 'unknown'
    }

    function Read-BlackboxGuestTray {
        param($Control)
        $actual = Read-BlackboxGuestToggle $Control
        $source = 'toggle'
        if ($actual -eq 'unknown') {
            # A tray-only fallback for an invokable button with no toggle
            # pattern. Require one explicit state caption. Absence, ambiguity
            # and Indeterminate must never be interpreted as Off.
            $on = $null -ne (Find-BlackboxGuestControl $captions.trayOn -TextOnly)
            $off = $null -ne (Find-BlackboxGuestControl $captions.trayOff -TextOnly)
            $source = 'unknown'
            if ($on -xor $off) {
                $actual = if ($on) { 'On' } else { 'Off' }
                $source = 'explicit_caption'
            }
        }
        $result.diagnostics.tray_read = $source
        $controls.tray.state = $actual
        return $actual
    }

    function Invoke-BlackboxGuestAction {
        param($Control)
        $null = Get-BlackboxGuestRoot
        $name = $Control.Current.Name
        if ($name -cnotin @($captions.settings, $captions.tray) -or
            -not $Control.Current.IsEnabled -or $Control.Current.IsOffscreen) {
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
        $owner = $null
        if (@(Get-BlackboxGuestProcess).Count -gt 0) {
            # A post-install launch may still be creating its window. Renderer
            # and GPU helpers by themselves are not an attached application.
            $owner = Wait-BlackboxGuestValue -Seconds 8 -Optional -Read { Get-BlackboxGuestWindow }
        }
        $result.attached = $null -ne $owner
        if ($null -eq $owner) {
            if ($result.diagnostics.ignored_dialog) { throw 'guest_ui_native_dialog' }
            $result.diagnostics.launch_requested = $true
            $null = Start-Process -FilePath $target -WorkingDirectory ([IO.Path]::GetDirectoryName($target)) -WindowStyle Normal -ArgumentList '--force-renderer-accessibility'
            $owner = Wait-BlackboxGuestValue -Seconds 35 -Read { Get-BlackboxGuestWindow }
        }
        # Keep a live process handle for exit status, including post-installer launches.
        $null = $owner.Handle
        $handle = $owner.MainWindowHandle
        $null = Get-BlackboxGuestRoot
        $result.diagnostics.verified_window = $true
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
                if (Find-BlackboxGuestControl $labels[$locale].cta -Key ('cta_' + $locale) -Visible) { return $locale }
            }
        }
        $result.language = $language
        $result.cta_found = $true
        $result.view_found = $true
        $captions = $labels[$language]

        $result.stage = 'settings'
        $settings = Wait-BlackboxGuestValue { Find-BlackboxGuestControl $captions.settings -Key 'settings' -Visible }
        Invoke-BlackboxGuestAction $settings
        $tray = Wait-BlackboxGuestValue { Find-BlackboxGuestControl $captions.tray -Key 'tray' -Visible }
        $result.settings_found = $true

        # Inspect only. Disabled controls on a provider-free machine cannot prove
        # the separate service-side launch policy or the state of real accounts.
        $result.stage = 'provider_controls'
        $providers = [ordered]@{ claude = 'Claude Code'; antigravity = 'Antigravity CLI' }
        foreach ($provider in $providers.Keys) {
            $observation = $controls[$provider]
            try {
                $disabled = Wait-BlackboxGuestValue -Seconds 5 -Optional -Read {
                    $control = Find-BlackboxGuestControl ($captions.allow + $providers[$provider]) -Key $provider
                    if ($null -eq $control) { return }
                    $observation.state = Read-BlackboxGuestToggle $control
                    if ($observation.state -notin @('On', 'Off')) {
                        $observation.outcome = 'state_unconfirmed'
                        return
                    }
                    if ($observation.enabled) { $observation.outcome = 'enabled'; return $false }
                    if ($observation.state -ne 'Off') { $observation.outcome = 'checked'; return $false }
                    $observation.outcome = 'disabled_and_off'
                    return $true
                }
                # These legacy flags describe only UIA IsEnabled and explicit
                # toggle state, never the cause of an unavailable control.
                $result[$provider + '_disabled'] = $disabled -eq $true
            } catch {
                $observation.outcome = 'read_error'
            }
        }

        $result.stage = 'tray'
        $tray = Wait-BlackboxGuestValue { Find-BlackboxGuestControl $captions.tray -Key 'tray' -Visible }
        $result.tray_before = Read-BlackboxGuestTray $tray
        if ($result.tray_before -eq 'On') { Invoke-BlackboxGuestAction $tray }
        elseif ($result.tray_before -ne 'Off') { throw 'guest_ui_unknown_tray' }
        $result.tray_disabled = Wait-BlackboxGuestValue {
            $traySwitch = Find-BlackboxGuestControl $captions.tray -Key 'tray' -Visible
            if ($traySwitch -and (Read-BlackboxGuestTray $traySwitch) -eq 'Off') { $true }
        }

        $result.stage = 'close'
        $null = Get-BlackboxGuestRoot
        $deadline = $clock.ElapsedMilliseconds + 45000
        $result.close_requested = $owner.CloseMainWindow()
        if (-not $result.close_requested -or -not $owner.WaitForExit(45000)) {
            throw 'guest_ui_close_timeout'
        }
        $result.exit_code = $owner.ExitCode
        do {
            $result.closed = @(Get-BlackboxGuestProcess).Count -eq 0
            if ($result.closed -or $clock.ElapsedMilliseconds -ge $deadline) { break }
            Start-Sleep -Milliseconds 250
        } while ($true)
        if (-not $result.closed) { throw 'guest_ui_helpers_still_running' }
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
        $kind = $_.Exception.GetType().Name
        $result.error_type = if ($kind -in @('ElementNotAvailableException', 'ElementNotEnabledException',
            'COMException', 'InvalidOperationException', 'RuntimeException', 'MethodInvocationException',
            'UnauthorizedAccessException', 'Win32Exception', 'ParameterBindingException')) { $kind } else { 'Other' }
        $reason = $_.Exception.Message
        $result.diagnostics.failure = if ($reason -cin @(
            'guest_ui_timeout', 'guest_ui_multiple_windows', 'guest_ui_owner_exited',
            'guest_ui_window_changed', 'guest_ui_owner_changed', 'guest_ui_unexpected_action',
            'guest_ui_action_unsupported', 'guest_ui_native_dialog', 'guest_ui_unknown_tray',
            'guest_ui_close_timeout', 'guest_ui_helpers_still_running'
        )) { $reason } else { 'automation_error' }
        $result.line = $_.InvocationInfo.ScriptLineNumber
    } finally {
        $result.elapsed_ms = $clock.ElapsedMilliseconds
    }
    return $result
}
