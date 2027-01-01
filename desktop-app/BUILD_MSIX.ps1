$ErrorActionPreference = 'Stop'

$releaseVersion = '0.2.2.3'
# The Store manifest must match the signed executable we package. Set this once
# from the executable version so an older EXE cannot be relabelled as a newer app.
$version = $releaseVersion
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$distRoot = Join-Path $root 'dist\msix'
$packageRoot = Join-Path $distRoot 'package'
$verifyRoot = Join-Path $distRoot 'verify'
$releaseExe = Join-Path $root "dist\release\Synbai-Nexus-Free-Forever-$releaseVersion-win-x64.exe"
$manifestTemplate = Join-Path $root 'store\Package.appxmanifest.template'
$assetBuilder = Join-Path $root 'store\make_assets.py'
$python = Join-Path $root '.build312\Scripts\python.exe'
$makeappx = Join-Path ${env:ProgramFiles(x86)} 'Windows Kits\10\bin\10.0.26100.0\x64\makeappx.exe'
$output = Join-Path $distRoot "Synbai-Nexus-Free-Forever-$version-x64.msix"

foreach ($required in @($releaseExe, $manifestTemplate, $assetBuilder, $python, $makeappx)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) { throw "Required MSIX input is missing: $required" }
}
$signature = Get-AuthenticodeSignature -LiteralPath $releaseExe
if ($signature.Status -ne 'Valid') { throw "Store package input EXE must have a valid Authenticode signature; current status: $($signature.Status)" }
if ($signature.SignerCertificate.Subject -notmatch 'CN=PLOESTEANU DAN VICTOR PFA') {
    throw "Unexpected application signer: $($signature.SignerCertificate.Subject)"
}

# Only remove generated staging directories that are direct children of dist\msix.
foreach ($generatedPath in @($packageRoot, $verifyRoot)) {
    $resolved = [System.IO.Path]::GetFullPath($generatedPath)
    $allowedPrefix = [System.IO.Path]::GetFullPath($distRoot) + [System.IO.Path]::DirectorySeparatorChar
    if (-not $resolved.StartsWith($allowedPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to clean path outside the MSIX output directory: $resolved"
    }
    if (Test-Path -LiteralPath $resolved) { Remove-Item -LiteralPath $resolved -Recurse -Force }
}
New-Item -ItemType Directory -Path (Join-Path $packageRoot 'Assets') -Force | Out-Null
New-Item -ItemType Directory -Path $distRoot -Force | Out-Null

$manifest = (Get-Content -LiteralPath $manifestTemplate -Raw).Replace('__VERSION__', $version)
[System.IO.File]::WriteAllText((Join-Path $packageRoot 'AppxManifest.xml'), $manifest, [System.Text.UTF8Encoding]::new($false))
Copy-Item -LiteralPath $releaseExe -Destination (Join-Path $packageRoot 'SynbaiNexus.exe') -Force

& $python $assetBuilder (Join-Path $root 'src\synbai_nexus\static\synbai-white-label-logo.webp') (Join-Path $packageRoot 'Assets')
if ($LASTEXITCODE -ne 0) { throw 'MSIX Store asset generation failed.' }

& $makeappx pack /d $packageRoot /p $output /o
if ($LASTEXITCODE -ne 0) { throw 'MakeAppx package creation failed.' }

& $makeappx unpack /p $output /d $verifyRoot /o
if ($LASTEXITCODE -ne 0) { throw 'MakeAppx package verification extraction failed.' }
$unpackedManifest = Get-Content -LiteralPath (Join-Path $verifyRoot 'AppxManifest.xml') -Raw
if ($unpackedManifest -notmatch [regex]::Escape('PLOESTEANUDANVICTORPFA.SynbaiNexus') -or
    $unpackedManifest -notmatch [regex]::Escape('CN=D5CE8D07-29FA-41D0-8F80-CE121122EAFC') -or
    $unpackedManifest -notmatch [regex]::Escape("Version=`"$version`"")) {
    throw 'Unpacked manifest identity/version does not match the Partner Center product.'
}
$sourceHash = (Get-FileHash -LiteralPath $releaseExe -Algorithm SHA256).Hash
$packageExeHash = (Get-FileHash -LiteralPath (Join-Path $verifyRoot 'SynbaiNexus.exe') -Algorithm SHA256).Hash
if ($sourceHash -ne $packageExeHash) { throw 'The packaged EXE differs from the signed release EXE.' }

Remove-Item -LiteralPath $verifyRoot -Recurse -Force
Get-Item -LiteralPath $output | Select-Object FullName, Length
Write-Output "Store MSIX created and unpack-verified. SHA256: $((Get-FileHash -LiteralPath $output -Algorithm SHA256).Hash)"
Write-Output 'The Store submission package is intentionally unsigned; Partner Center signs Store packages during publishing.'
