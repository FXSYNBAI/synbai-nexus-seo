$ErrorActionPreference = 'Stop'
$version = '0.2.2.3'
$tenantId = '11790f92-f62e-4a2b-9df7-e87b0b9e9292'
$accountName = 'synbai'
$profileName = 'SynbaiPublic'
$endpoint = 'https://plc.codesigning.azure.net'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$workspace = Split-Path -Parent $root
$az = Join-Path $workspace '.azurecli\Scripts\az.bat'
$env:PATH = (Join-Path $workspace '.azurecli\Scripts') + ';' + $env:PATH
$dlib = Join-Path $env:LOCALAPPDATA 'Microsoft\MicrosoftArtifactSigningClientTools\Azure.CodeSigning.Dlib.dll'
$sdkRoot = Join-Path ${env:ProgramFiles(x86)} 'Windows Kits\10\bin'
$signtool = Get-ChildItem -Path $sdkRoot -Filter signtool.exe -Recurse -ErrorAction Stop |
    Where-Object FullName -Match '\\x64\\signtool\.exe$' |
    Sort-Object { [version]($_.Directory.Parent.Name) } -Descending |
    Select-Object -First 1 -ExpandProperty FullName
$release = Join-Path $root 'dist\release'
$files = @(
    (Join-Path $release "Synbai-Nexus-Free-Forever-$version-win-x64.exe"),
    (Join-Path $release "Synbai-Nexus-Free-Forever-Setup-$version-win-x64.exe")
)

foreach ($required in @($az, $dlib, $signtool) + $files) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) { throw "Required signing input is missing: $required" }
}

# Authenticate only if this local Azure CLI has no usable session for the signing tenant.
$accountTenant = & $az account show --query tenantId --output tsv 2>$null
if ($LASTEXITCODE -ne 0 -or $accountTenant -ne $tenantId) {
    & $az login --tenant $tenantId
    if ($LASTEXITCODE -ne 0) { throw 'Azure CLI sign-in did not complete.' }
}
$tokenJson = & $az account get-access-token --tenant $tenantId --resource 'https://codesigning.azure.net' --output json 2>$null
if ($LASTEXITCODE -ne 0 -or -not $tokenJson) { throw 'Azure CLI cannot obtain an Artifact Signing access token.' }
$null = $tokenJson | ConvertFrom-Json

$metadata = Join-Path ([System.IO.Path]::GetTempPath()) ("artifact-signing-" + [guid]::NewGuid().ToString('N') + '.json')
try {
    $metadataContent = @{
        Endpoint = $endpoint
        CodeSigningAccountName = $accountName
        CertificateProfileName = $profileName
        CorrelationId = "synbai-$version"
        ExcludeCredentials = @('ManagedIdentityCredential','WorkloadIdentityCredential','SharedTokenCacheCredential','VisualStudioCredential','VisualStudioCodeCredential','AzurePowerShellCredential','AzureDeveloperCliCredential','InteractiveBrowserCredential')
    } | ConvertTo-Json -Depth 4
    [System.IO.File]::WriteAllText($metadata, $metadataContent, [System.Text.UTF8Encoding]::new($false))

    foreach ($file in $files) {
        & $signtool sign /v /fd SHA256 /tr 'http://timestamp.acs.microsoft.com' /td SHA256 /dlib $dlib /dmdf $metadata $file
        if ($LASTEXITCODE -ne 0) { throw "Artifact Signing failed for $([System.IO.Path]::GetFileName($file))." }
        & $signtool verify /pa /all /v $file
        if ($LASTEXITCODE -ne 0) { throw "SignTool verification failed for $([System.IO.Path]::GetFileName($file))." }
        $signature = Get-AuthenticodeSignature -LiteralPath $file
        if ($signature.Status -ne 'Valid') { throw "Authenticode status is $($signature.Status) for $([System.IO.Path]::GetFileName($file))." }
        Write-Output "$([System.IO.Path]::GetFileName($file)): $($signature.Status); signer $($signature.SignerCertificate.Subject)"
    }
}
finally {
    Remove-Item -LiteralPath $metadata -Force -ErrorAction SilentlyContinue
}
