# Run only inside the disposable guest created by windows_portable.py.
param([Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{32}$')][string]$Nonce)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$incoming = 'C:\ABXInput'
$output = 'C:\ABXResult'
$root = 'C:\GuestReview'
if (-not [Security.Principal.WindowsIdentity]::GetCurrent().IsSystem -or
    [Diagnostics.Process]::GetCurrentProcess().SessionId -ne 0 -or
    -not (Test-Path -LiteralPath 'C:\Users\WDAGUtilityAccount' -PathType Container) -or
    [IO.File]::ReadAllText("$incoming\nonce.txt") -cne $Nonce -or (Test-Path -LiteralPath $root)) { exit 12 }
$machine = Get-CimInstance Win32_ComputerSystem
if ($machine.Model -ne 'Virtual Machine' -or $machine.Manufacturer -ne 'Microsoft Corporation') { exit 13 }

function Assert-PortableGuestOffline {
    if (@(Get-NetAdapter -ErrorAction Stop | Where-Object { $_.Status -eq 'Up' }).Count -ne 0) { throw 'network' }
    if (@(Get-NetRoute -ErrorAction Stop | Where-Object {
        $_.DestinationPrefix -in '0.0.0.0/0','::/0'
    }).Count -ne 0) { throw 'network' }
}

$report = [ordered]@{
    session = 'guest-local-system'
    nonce_sha256 = (Get-FileHash -LiteralPath "$incoming\nonce.txt").Hash.ToLowerInvariant()
    result = 'FAIL'
    stage = 'offline'
}
$utf8 = [Text.UTF8Encoding]::new($false)
try {
    Assert-PortableGuestOffline
    $report.offline_start = $true
    $report.stage = 'validate'
    $null = New-Item -ItemType Directory -Path $root
    $checks = Get-Content -LiteralPath "$incoming\inputs.json" -Raw | ConvertFrom-Json
    foreach ($name in 'tools.zip','node.exe','portable.zip') {
        Copy-Item -LiteralPath "$incoming\$name" -Destination "$root\$name"
        if ((Get-FileHash -LiteralPath "$root\$name").Hash -ine $checks.$name) { throw 'changed input' }
    }
    $report.stage = 'extract'
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory("$root\tools.zip", $root)
    [IO.Compression.ZipFile]::ExtractToDirectory("$root\portable.zip", "$root\Portable")
    $env:ABX_DISPOSABLE_GUEST = '1'
    $env:ABX_GUEST_NONCE = $Nonce
    $env:Path = "$root;C:\Windows\System32;C:\Windows;C:\Windows\System32\WindowsPowerShell\v1.0"
    $env:PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD = '1'
    $env:TEMP = "$root\temp"
    $env:TMP = $env:TEMP
    $null = New-Item -ItemType Directory -Path $env:TEMP
    Set-Location -LiteralPath "$root\src"
    $report.stage = 'first-use'
    $argv = @(
        'acceptance\portable_desktop.cjs', '--sandbox-session-zero', '--first-use',
        '--root', "$root\Portable\Agent Blackbox",
        '--sha256', 'c44efd07e4e99849ee9cedf9c4a91bea89a0f4859cb098b5bd4d20342120086c',
        '--tree-sha256', 'aa4e224b389c537f24cf116d714b5cf62b215371c8eb399702822280043c6aa7'
    )
    $ErrorActionPreference = 'Continue'
    try {
        $lines = & "$root\node.exe" @argv 2> "$root\diagnostic.txt"
        $report.exit_code = $LASTEXITCODE
    } finally { $ErrorActionPreference = 'Stop' }
    if ($report.exit_code -ne 0 -or @($lines).Count -ne 1) { throw 'trial failed' }
    $result = $lines | ConvertFrom-Json
    if ($result.status -cne 'PASS' -or $result.nonce_sha256 -cne $report.nonce_sha256) { throw 'wrong trial' }
    $report.stage = 'verify'
    Assert-PortableGuestOffline
    $report.offline_end = $true
    [IO.File]::WriteAllText("$output\first-use.json", ([string]$lines + [char]10), $utf8)
    $report.result = 'PASS'
    $report.stage = 'complete'
} catch {
    $report.failure_line = $_.InvocationInfo.ScriptLineNumber
}
[IO.File]::WriteAllText("$output\finish.json", ($report | ConvertTo-Json -Compress), $utf8)
