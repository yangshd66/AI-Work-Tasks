#Requires -Version 7.0
# Destructive lifecycle tests belong only on a fresh GitHub-hosted runner.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (-not $IsWindows -or $env:GITHUB_ACTIONS -cne 'true' -or
    $env:RUNNER_ENVIRONMENT -cne 'github-hosted' -or $env:RUNNER_OS -cne 'Windows') {
    throw 'Installer tests require a disposable GitHub-hosted Windows runner.'
}
if ($env:AI_WORK_TASKS_DATA_DIR -or $env:AI_WORK_MANAGE_DATA_DIR) {
    throw 'Refusing to run with custom AI Work data directories.'
}

function Invoke-AiWorkBinary([string]$Path, [string[]]$Arguments) {
    $process = Start-Process -FilePath $Path -ArgumentList $Arguments -WindowStyle Hidden -PassThru -Wait
    if ($process.ExitCode -ne 0) {
        throw "$Path failed with exit code $($process.ExitCode)"
    }
}

function Assert-AiWorkData($App) {
    if ((Get-Content -LiteralPath $App.Marker -Raw) -cne $App.Token) {
        throw "$($App.Name) user data changed during setup or uninstall."
    }
}

$dist = Join-Path (Split-Path -Parent $PSScriptRoot) 'dist'
$menu = [Environment]::GetFolderPath('Programs', 'DoNotVerify')
$desktop = [Environment]::GetFolderPath('DesktopDirectory', 'DoNotVerify')
$uninstall = 'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall'
$silent = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART')

# Check both products before installing either. Never run a pre-existing uninstaller.
$apps = foreach ($label in 'Tasks', 'Manage') {
    $name = "AI Work $label"
    $product = $label.ToLowerInvariant()
    $key = "com.aiwork.$($product)_is1"
    $setup = Join-Path $dist "AI-Work-$label-Windows-x64-Setup.exe"
    $program = Join-Path $env:LOCALAPPDATA "Programs\$name"
    $data = Join-Path $env:LOCALAPPDATA $name
    $group = Join-Path $menu $name
    $registration = "HKCU:\$uninstall\$key"
    if (-not (Test-Path -LiteralPath $setup -PathType Leaf)) { throw "Missing $setup" }
    if (Get-Process -Name $name -ErrorAction SilentlyContinue) { throw "$name is already running." }
    foreach ($path in @($registration, $program, $data, $group, "$desktop\$name.lnk",
            "HKLM:\$uninstall\$key", "HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\$key",
            "$env:ProgramFiles\$name", "${env:ProgramFiles(x86)}\$name")) {
        if (Test-Path -LiteralPath $path) { throw "Refusing to touch existing $path" }
    }
    [pscustomobject]@{
        Name = $name
        Product = $product
        Setup = $setup
        Program = $program
        Exe = Join-Path $program "$name.exe"
        Shortcut = Join-Path $group "$name.lnk"
        Registration = $registration
        Data = $data
        Marker = Join-Path $data 'installer-test.txt'
        Token = [guid]::NewGuid().ToString()
    }
}

foreach ($app in $apps) {
    New-Item -ItemType Directory -Path $app.Data | Out-Null
    Set-Content -LiteralPath $app.Marker -NoNewline -Value $app.Token
    foreach ($action in 'Install', 'Reinstall') {
        Write-Host "$action $($app.Name)"
        Invoke-AiWorkBinary $app.Setup $silent
        Assert-AiWorkData $app
        $pin = Join-Path $app.Program '_internal\app.env'
        if ((Get-Content -LiteralPath $pin -Raw).Trim() -cne "AI_WORK_APP=$($app.Product)" -or
            -not (Test-Path -LiteralPath $app.Shortcut -PathType Leaf) -or
            -not (Test-Path -LiteralPath $app.Registration)) {
            throw "Wrong product or incomplete installation of $($app.Name)"
        }
        Invoke-AiWorkBinary $app.Exe @('--self-test', '--headless')
    }
}

foreach ($app in $apps) {
    Write-Host "Uninstall $($app.Name)"
    Invoke-AiWorkBinary (Join-Path $app.Program 'unins000.exe') $silent
    foreach ($path in $app.Exe, $app.Shortcut, $app.Registration) {
        if (Test-Path -LiteralPath $path) { throw "Uninstaller left $path" }
    }
    foreach ($other in $apps) { Assert-AiWorkData $other }
}
