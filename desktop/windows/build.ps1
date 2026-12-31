# Run from an activated desktop environment with Node.js and npm on PATH.
param([string]$Version)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$tools = Join-Path $root 'desktop\build\inno'
$output = Join-Path $root 'desktop\dist'
New-Item -Path $tools -ItemType Directory -Force | Out-Null

function Get-VerifiedFile([string]$Url, [string]$File, [string]$Sha256) {
    if (!(Test-Path -LiteralPath $File) -or (Get-FileHash -LiteralPath $File).Hash -ne $Sha256) {
        Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $File
    }
    if ((Get-FileHash -LiteralPath $File).Hash -ne $Sha256) {
        throw "SHA-256 mismatch: $File"
    }
}

# Portable compiler, isolated from system-wide installations.
$zip = Join-Path $tools 'tools.innosetup.6.7.3.zip'
Get-VerifiedFile 'https://api.nuget.org/v3-flatcontainer/tools.innosetup/6.7.3/tools.innosetup.6.7.3.nupkg' `
    $zip 'F780898E402FF80612CC8D9FCB8C6E02932BD1CB4C900FFDAA31F9341CFB49F4'
$compiler = Join-Path $tools '6.7.3'
Expand-Archive -LiteralPath $zip -DestinationPath $compiler -Force
$iscc = Join-Path $compiler 'tools\ISCC.exe'
Get-VerifiedFile 'https://raw.githubusercontent.com/jrsoftware/issrc/6ef32198ef1f7b7b375cd4b6b90896c2a58eb4c2/Files/Languages/ChineseSimplified.isl' `
    (Join-Path $compiler 'tools\Languages\ChineseSimplified.isl') 'E0B0B350E2245F3C5E65586DFE43D574F6E7F06F2261149ABA284954B3FC9A8D'

$buildArgs = @((Join-Path $root 'desktop\build.py'), '--smoke', '--iscc', $iscc)
if ($Version) { $buildArgs += @('--version', $Version) }
python @buildArgs
if ($LASTEXITCODE -ne 0) { throw 'Windows build or smoke test failed' }
$checksums = foreach ($product in 'Tasks', 'Manage') {
    foreach ($suffix in 'Windows-x64-Setup.exe', 'Windows.zip') {
        $name = "AI-Work-$product-$suffix"
        $hash = Get-FileHash -LiteralPath (Join-Path $output $name) -Algorithm SHA256
        "$($hash.Hash.ToLowerInvariant())  $name"
    }
}
$checksums | Set-Content -LiteralPath (Join-Path $output 'Windows-SHA256SUMS.txt') -Encoding ascii
