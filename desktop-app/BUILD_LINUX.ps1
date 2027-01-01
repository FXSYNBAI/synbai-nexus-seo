$ErrorActionPreference = 'Stop'

$version = '0.2.2.3'
$workspace = Split-Path -Parent $MyInvocation.MyCommand.Path
$docker = Get-Command docker.exe -ErrorAction SilentlyContinue
if (-not $docker) {
    $dockerPath = 'C:\Program Files\Docker\Docker\resources\bin\docker.exe'
    if (-not (Test-Path -LiteralPath $dockerPath)) { throw 'Docker Desktop CLI was not found.' }
} else {
    $dockerPath = $docker.Source
}

$osType = & $dockerPath info --format '{{.OSType}}'
if ($LASTEXITCODE -ne 0 -or $osType.Trim() -ne 'linux') {
    throw 'Docker Desktop must be running with Linux containers enabled.'
}

$tag = "synbai-nexus-linux-builder:$version"
$out = Join-Path $workspace 'dist\linux'
New-Item -ItemType Directory -Force -Path $out | Out-Null

& $dockerPath build --pull --build-arg "APP_VERSION=$version" -f (Join-Path $workspace 'docker\linux.Dockerfile') -t $tag $workspace
if ($LASTEXITCODE -ne 0) { throw 'Linux container build failed.' }

$containerId = (& $dockerPath create $tag).Trim()
if ($LASTEXITCODE -ne 0 -or -not $containerId) { throw 'Could not create the completed build container.' }
try {
    & $dockerPath cp "${containerId}:/out/." $out
    if ($LASTEXITCODE -ne 0) { throw 'Could not copy Linux release files out of the container.' }
} finally {
    & $dockerPath rm $containerId | Out-Null
}

Write-Host "Linux release files are in $out"
